"""Backtest: stesso motore di segnali, rischio e simulazione del live. Nessun lookahead.

Come si evita il lookahead: l'analisi è causale (testato) e il contesto 'as-of' legge solo barre già chiuse;
lo stato di conto/posizioni a un istante t usa solo operazioni la cui uscita è avvenuta PRIMA di t.
Limiti dichiarati: spread fisso assunto (non esiste storico bid/ask), swap/commissioni da parametri,
nessun survivorship bias (si usa l'intero periodo richiesto, nessun filtro sui risultati).
"""

from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from davicash.analysis.flow.types import FBar
from davicash.data.market_hours import is_market_open
from davicash.data.timeframes import TF_MINUTES, session_origin
from davicash.news.engine import NewsEvent, NewsParams, blackout
from davicash.radar.adjust import RadarCtx
from davicash.radar.view import build_view, radar_tfs
from davicash.trading.context import build_context
from davicash.trading.paper import TradeResult, simulate
from davicash.trading.params import (
    STRATEGY_VERSION,
    DecayParams,
    InstrumentSpec,
    RadarParams,
    RiskParams,
    SimParams,
    StrategyParams,
)
from davicash.trading.risk import AccountState, GateInputs, OpenPos
from davicash.trading.signals import Conf, decide
from davicash.trading.stats import TradeRec, full_report

FAMILIES = ["ema", "pattern", "structure", "fvg", "ob", "sweep", "volume", "htf", "space"]


@dataclass
class BtTrade:
    fingerprint: str
    tf: str
    direction: str
    score: float
    created_ts: datetime
    plan: dict[str, Any]
    result: TradeResult
    families: list[str]
    explanation: list[str]
    confs: dict[str, Conf] = field(default_factory=dict)


@dataclass
class BacktestResult:
    tf: str
    start: datetime
    end: datetime
    trades: list[BtTrade]
    decisions: dict[str, int]
    report: dict[str, Any]
    equity: list[tuple[str, float]]
    coverage: dict[str, Any]
    assumptions: list[str]
    params: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "tf": self.tf,
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "decisions": self.decisions,
            "report": self.report,
            "equity": self.equity,
            "coverage": self.coverage,
            "assumptions": self.assumptions,
            "params": self.params,
            "trades": [
                {
                    "fingerprint": t.fingerprint,
                    "tf": t.tf,
                    "direction": t.direction,
                    "score": t.score,
                    "created_ts": t.created_ts.isoformat(),
                    "plan": t.plan,
                    "families": t.families,
                    "explanation": t.explanation,
                    "status": t.result.status,
                    "filled": t.result.filled,
                    "pnl": t.result.pnl,
                    "r": t.result.r,
                    "entry_ts": t.result.entry_ts.isoformat() if t.result.entry_ts else None,
                    "exit_ts": t.result.exit_ts.isoformat() if t.result.exit_ts else None,
                    "events": [e.to_dict() for e in t.result.events],
                    "costs": t.result.costs,
                    "ambiguous_bars": t.result.ambiguous_bars,
                }
                for t in self.trades
            ],
        }


def coverage_report(m1_ts: set[datetime], start: datetime, end: datetime) -> dict[str, Any]:
    """Quota di minuti con mercato aperto per cui esiste una candela M1 nel periodo."""
    expected = have = 0
    t = start.replace(second=0, microsecond=0)
    while t < end:
        if is_market_open(t):
            expected += 1
            have += t in m1_ts
        t += timedelta(minutes=1)
    frac = have / expected if expected else 0.0
    return {
        "expected_minutes": expected,
        "present_minutes": have,
        "fraction": frac,
        "sufficient": frac >= 0.95,
    }


def run_backtest(
    bars_by_tf: dict[str, list[FBar]],
    tf: str,
    start: datetime,
    end: datetime,
    strategy: StrategyParams,
    risk: RiskParams,
    inst: InstrumentSpec,
    sim: SimParams,
    news_events: list[NewsEvent] | None = None,
    news_params: NewsParams | None = None,
    coverage: dict[str, Any] | None = None,
    decay: DecayParams | None = None,
    radar: RadarParams | None = None,
) -> BacktestResult:
    strategy.validate()
    dparams = decay or DecayParams()
    inst.validate()
    need = {tf, *strategy.htf_map.get(tf, ()), *(radar_tfs(radar) if radar is not None else ())}
    ctx = build_context(bars_by_tf, strategy, need)
    S = ctx.states[tf]
    fine = bars_by_tf.get("M1") or S.bars
    fine_ts = [b.ts for b in fine]
    trades: list[BtTrade] = []
    seen: set[str] = set()
    counts = {"evaluated": 0, "no_trade": 0, "watch": 0, "blocked": 0, "signal": 0, "duplicate": 0}
    dur = timedelta(minutes=TF_MINUTES[tf])
    news = news_events or []
    npar = news_params or NewsParams(enabled=False)
    for i in range(len(S.bars)):
        t = S.close_ts[i]
        if S.bars[i].ts < start or t > end or i < strategy.min_bars:
            continue
        counts["evaluated"] += 1
        day0 = session_origin(t)
        realized, open_pos = 0.0, []
        for bt in trades:
            r = bt.result
            if bt.created_ts > t:
                continue
            if r.exit_ts is not None and r.exit_ts <= t:
                if r.filled and r.exit_ts >= day0:
                    realized += r.pnl
            else:
                open_pos.append(
                    OpenPos(
                        bt.plan["direction_internal"],
                        bt.plan["entry"],
                        bt.plan["risk_amount"],
                        bt.tf,
                        bt.fingerprint,
                    )
                )
        bo = blackout(t, news, npar)
        gates = GateInputs(
            data_ok=True,
            news_blackout=bo.reason if bo.active else None,
            known_fingerprints=frozenset(seen),
        )
        rc = (
            RadarCtx(build_view(ctx, t, radar, strategy.min_bars), radar)
            if radar is not None
            else None
        )
        dec = decide(ctx, tf, i, strategy, risk, inst, AccountState(realized, open_pos), gates, rc)
        if dec.kind != "signal":
            counts[dec.kind] += 1
            continue
        if dec.fingerprint in seen:
            counts["duplicate"] += 1
            continue
        assert dec.plan is not None and dec.fingerprint is not None
        seen.add(dec.fingerprint)
        counts["signal"] += 1
        k0 = bisect_left(fine_ts, t)
        res = simulate(
            dec.plan,
            fine[k0:],
            t,
            t + strategy.validity_bars * dur,
            risk,
            inst,
            sim,
            tf_minutes=TF_MINUTES[tf],
            max_bars=strategy.validity_bars,
            decay=dparams,
        )
        pd = dec.plan.to_dict()
        pd["direction_internal"] = dec.plan.direction
        trades.append(
            BtTrade(
                dec.fingerprint,
                tf,
                dec.direction or "",
                dec.score,
                t,
                pd,
                res,
                dec.families,
                dec.explanation,
                dec.confs,
            )
        )
    recs = [
        TradeRec(
            bt.tf,
            bt.direction,
            bt.result.pnl,
            bt.result.r or 0.0,
            bt.result.entry_ts or bt.created_ts,
            bt.result.exit_ts or bt.created_ts,
            tuple(bt.families),
            STRATEGY_VERSION,
            bt.score,
        )
        for bt in trades
        if bt.result.filled and bt.result.final
    ]
    report = full_report(recs, risk.capital, FAMILIES)
    report["signals_total"] = counts["signal"]
    report["not_filled"] = sum(1 for b in trades if not b.result.filled)
    report["open_at_end"] = sum(1 for b in trades if b.result.filled and not b.result.final)
    report["ambiguous_bars"] = sum(b.result.ambiguous_bars for b in trades)
    eq, curve = risk.capital, []
    for rec in sorted(recs, key=lambda x: x.closed):
        eq += rec.pnl
        curve.append((rec.closed.isoformat(), eq))
    assumptions = [
        f"spread fisso assunto {sim.spread:.2f} (nessuno storico bid/ask disponibile)",
        f"slippage assunto: max({risk.slippage_min}, {risk.slippage_atr} x ATR)",
        f"commissioni {sim.commission_per_lot}/lotto/lato; swap long {sim.swap_long_per_lot_night}, short {sim.swap_short_per_lot_night} per lotto/notte",
        "stop e target nella stessa barra: assunto lo stop (prudente); simulazione su barre M1 se disponibili",
        "nessun lookahead: contesto as-of; stato del conto solo da operazioni già chiuse",
        "risultati NON garantiscono performance future",
    ]
    return BacktestResult(
        tf,
        start,
        end,
        trades,
        counts,
        report,
        curve,
        coverage or {},
        assumptions,
        {
            "strategy": strategy.to_dict(),
            "risk": risk.to_dict(),
            "sim": sim.to_dict(),
            "instrument": inst.name,
            "news": npar.enabled,
        },
    )
