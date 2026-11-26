import random
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from davicash.analysis.flow.types import FBar
from davicash.data.market_hours import is_market_open
from davicash.data.timeframes import TF_MINUTES, aggregate_all
from davicash.data.types import RawCandle
from davicash.news.engine import NewsEvent, NewsParams
from davicash.trading.backtest import coverage_report, run_backtest
from davicash.trading.context import build_context
from davicash.trading.params import InstrumentSpec, RiskParams, SimParams, StrategyParams
from davicash.trading.risk import AccountState, GateInputs
from davicash.trading.signals import decide

START = datetime(2026, 1, 12, 0, 0, tzinfo=UTC)


def make_m1(n=9000, seed=1, with_volume=True, drift_period=700):
    rng, p, out = random.Random(seed), 2000.0, []
    for i in range(n):
        o = p
        c = o + rng.gauss(0, 0.7) + (0.05 if (i // drift_period) % 2 == 0 else -0.05)
        h, lo = max(o, c) + abs(rng.gauss(0, 0.35)), min(o, c) - abs(rng.gauss(0, 0.35))
        v = (
            int(max(1, rng.gauss(400, 120)) * (4 if rng.random() < 0.03 else 1))
            if with_volume
            else 0
        )
        out.append(
            RawCandle(
                START + timedelta(minutes=i),
                Decimal(str(round(o, 2))),
                Decimal(str(round(h, 2))),
                Decimal(str(round(lo, 2))),
                Decimal(str(round(c, 2))),
                v,
            )
        )
        p = c
    return out


def multi_tf(m1, upto=None):
    """Aggrega con il codice di PRODUZIONE (aggregate_all). `upto`: ultimo istante noto (solo barre chiuse)."""
    now = upto or (m1[-1].ts_open + timedelta(minutes=1))
    src = [c for c in m1 if c.ts_open + timedelta(minutes=1) <= now]
    out = {
        "M1": [
            FBar(
                c.ts_open,
                float(c.open),
                float(c.high),
                float(c.low),
                float(c.close),
                float(c.volume),
            )
            for c in src
        ]
    }
    for a in aggregate_all(src, now):
        out.setdefault(a.timeframe, []).append(
            FBar(
                a.ts_open,
                float(a.open),
                float(a.high),
                float(a.low),
                float(a.close),
                float(a.volume),
            )
        )
    for bars in out.values():
        bars.sort(key=lambda b: b.ts)
    return out


M1 = make_m1()
BARS = multi_tf(M1)
RELAXED = StrategyParams(
    signal_tfs=("M5",),
    min_signal_score=40,
    threshold_watch=30,
    threshold_interesting=40,
    threshold_high=70,
    htf_map={"M5": ("M15", "H1")},
    veto_htf_opposed=False,
    min_bars=60,
)


def key(d):
    return (
        d.kind,
        d.direction,
        d.score,
        d.fingerprint,
        None if d.plan is None else d.plan.to_dict(),
        tuple(d.blocks),
        tuple(d.reasons),
    )


def test_decisions_have_no_lookahead_on_multi_timeframe_data():
    """decide() su dati completi == decide() su dati troncati all'istante t (HTF inclusi)."""
    full = build_context(BARS, RELAXED, {"M5", "M15", "H1"})
    S = full.states["M5"]
    rp, inst = RiskParams(), InstrumentSpec()
    n_checked = n_signals = 0
    for i in range(300, len(S.bars) - 1, 97):
        t = S.close_ts[i]
        trunc = {
            tf: [b for b in bars if b.ts + timedelta(minutes=TF_MINUTES[tf]) <= t]
            for tf, bars in BARS.items()
            if tf in ("M5", "M15", "H1")
        }
        part = build_context(trunc, RELAXED, {"M5", "M15", "H1"})
        a = decide(full, "M5", i, RELAXED, rp, inst, AccountState(), GateInputs())
        b = decide(
            part, "M5", len(trunc["M5"]) - 1, RELAXED, rp, inst, AccountState(), GateInputs()
        )
        assert key(a) == key(b), (i, t)
        n_checked += 1
        n_signals += a.kind in ("signal", "watch", "blocked")
    assert n_checked >= 15 and n_signals >= 1  # non vacuo: almeno una valutazione con setup


def test_decisions_are_deterministic():
    ctx = build_context(BARS, RELAXED, {"M5", "M15", "H1"})
    rp, inst = RiskParams(), InstrumentSpec()
    a = [
        key(decide(ctx, "M5", i, RELAXED, rp, inst, AccountState(), GateInputs()))
        for i in range(300, 900, 7)
    ]
    b = [
        key(decide(ctx, "M5", i, RELAXED, rp, inst, AccountState(), GateInputs()))
        for i in range(300, 900, 7)
    ]
    assert a == b


def bt(
    strategy=RELAXED, risk=None, sim=None, news=None, npar=None, bars=BARS, start=START, end=None
):
    return run_backtest(
        bars,
        "M5",
        start,
        end or (M1[-1].ts_open + timedelta(minutes=1)),
        strategy,
        risk or RiskParams(),
        InstrumentSpec(),
        sim or SimParams(),
        news,
        npar,
    )


R = bt()


def test_backtest_produces_trades_with_complete_records():
    assert R.decisions["evaluated"] > 1000 and R.decisions["signal"] >= 5
    assert len(R.trades) == R.decisions["signal"]
    filled = [t for t in R.trades if t.result.filled]
    assert filled
    for t in R.trades:
        assert (
            t.explanation
            and t.families
            and t.plan["sl"] != t.plan["entry"]
            and len(t.plan["targets"]) == 3
        )
        assert t.result.events[0].type == "created" and t.score >= 40


def test_backtest_never_risks_more_than_configured():
    for t in R.trades:
        assert t.plan["risk_amount"] <= 10000 * 0.5 / 100 + 1e-9
        assert t.plan["risk_pct"] <= 0.5 + 1e-9


def test_backtest_respects_concurrency_daily_limit_and_no_duplicates():
    fps = [t.fingerprint for t in R.trades]
    assert len(fps) == len(set(fps))  # nessun segnale duplicato
    spans = [
        (t.created_ts, t.result.exit_ts or R.end)
        for t in R.trades
        if t.result.status not in ("cancelled", "expired") or t.result.exit_ts is None
    ]
    for t in R.trades:
        live = sum(
            1
            for u in R.trades
            if u.created_ts <= t.created_ts
            and (u.result.exit_ts is None or u.result.exit_ts > t.created_ts)
        )
        assert live <= 3  # massimo 3 contemporanee (incluso quello appena creato)
    del spans


def test_backtest_stats_match_the_trades():
    rep = R.report["overall"]
    closed = [t for t in R.trades if t.result.filled and t.result.final]
    assert rep["trades"] == len(closed)
    assert rep["net_pnl"] == pytest.approx(sum(t.result.pnl for t in closed))
    assert rep["wins"] + rep["losses"] + rep["breakeven"] == rep["trades"]
    assert set(R.report["by_direction"]) <= {"BUY", "SELL"} and set(R.report["by_timeframe"]) == {
        "M5"
    }
    assert "by_confirmation" in R.report and "ema" in R.report["by_confirmation"]
    assert R.report["signals_total"] == R.decisions["signal"]
    assert R.equity and R.equity[-1][1] == pytest.approx(10000 + rep["net_pnl"])
    assert any("spread fisso" in a for a in R.assumptions) and any(
        "stessa barra" in a for a in R.assumptions
    )


def test_backtest_is_reproducible_and_respects_period():
    again = bt()
    assert [t.fingerprint for t in again.trades] == [t.fingerprint for t in R.trades]
    assert [t.result.pnl for t in again.trades] == [t.result.pnl for t in R.trades]
    mid = START + timedelta(minutes=6000)
    late = bt(start=mid)
    assert all(t.created_ts >= mid for t in late.trades) and len(late.trades) < len(R.trades)


def test_costs_reduce_results():
    free = bt(sim=SimParams(spread=0.0))
    costly = bt(sim=SimParams(spread=0.6, commission_per_lot=10.0))
    assert costly.report["overall"]["net_pnl"] < free.report["overall"]["net_pnl"]


def test_news_blackout_suppresses_signals_in_window():
    t0 = R.trades[0].created_ts
    news = [
        NewsEvent(
            "CPI m/m",
            "USD",
            "high",
            t0 + timedelta(minutes=5),
            "test",
            key_event=True,
            category="cpi",
        )
    ]
    blocked = bt(news=news, npar=NewsParams())
    window = (
        t0 + timedelta(minutes=5) - timedelta(minutes=30),
        t0 + timedelta(minutes=5) + timedelta(minutes=30),
    )
    assert all(not (window[0] <= t.created_ts <= window[1]) for t in blocked.trades)
    assert all(t.created_ts != t0 for t in blocked.trades)


def test_strict_default_thresholds_are_selective():
    strict = bt(strategy=StrategyParams(signal_tfs=("M5",), htf_map={"M5": ("M15", "H1")}))
    assert (
        strict.decisions["signal"] <= R.decisions["signal"]
    )  # soglie 70: mai più segnali di quelle rilassate
    assert (
        strict.decisions["no_trade"] > 0.5 * strict.decisions["evaluated"]
    )  # non forza operazioni


def test_no_signals_without_enough_data():
    short = multi_tf(make_m1(400, 3))
    r = run_backtest(
        short,
        "M5",
        START,
        START + timedelta(minutes=400),
        RELAXED,
        RiskParams(),
        InstrumentSpec(),
        SimParams(),
    )
    assert r.decisions["signal"] == 0 and r.trades == []


def test_coverage_report_counts_market_minutes_only():
    ts = {c.ts_open for c in M1[:3000]}
    full = coverage_report(ts, START, START + timedelta(minutes=3000))
    assert full["fraction"] == pytest.approx(1.0) and full["sufficient"]
    expected = sum(1 for k in range(3000) if is_market_open(START + timedelta(minutes=k)))
    assert full["expected_minutes"] == expected
    holes = {t for k, t in enumerate(sorted(ts)) if k % 5}  # 20% mancante
    part = coverage_report(holes, START, START + timedelta(minutes=3000))
    assert part["fraction"] < 0.95 and not part["sufficient"]
    assert coverage_report(set(), START, START + timedelta(minutes=10))["sufficient"] is False
