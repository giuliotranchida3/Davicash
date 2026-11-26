"""Statistiche di performance. Calcolate SOLO sulle operazioni eseguite (filled) e chiuse."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass
class TradeRec:
    tf: str
    direction: str  # BUY | SELL
    pnl: float
    r: float
    opened: datetime
    closed: datetime
    families: tuple[str, ...] = ()
    strategy: str = "strategy-1"
    score: float = 0.0
    meta: dict[str, Any] = field(default_factory=dict)


def summary(trades: list[TradeRec], capital: float) -> dict[str, Any]:
    ts = sorted(trades, key=lambda t: t.closed)
    n = len(ts)
    if n == 0:
        return {
            "trades": 0,
            "wins": 0,
            "losses": 0,
            "win_rate": None,
            "profit_factor": None,
            "expectancy": None,
            "expectancy_r": None,
            "avg_win": None,
            "avg_loss": None,
            "payoff": None,
            "gross_profit": 0.0,
            "gross_loss": 0.0,
            "net_pnl": 0.0,
            "max_drawdown": 0.0,
            "max_drawdown_pct": 0.0,
            "max_consecutive_losses": 0,
        }
    wins = [t.pnl for t in ts if t.pnl > 0]
    losses = [t.pnl for t in ts if t.pnl < 0]
    gp, gl = sum(wins), -sum(losses)
    eq, peak, mdd, mdd_pct = capital, capital, 0.0, 0.0
    cons, max_cons = 0, 0
    for t in ts:
        eq += t.pnl
        peak = max(peak, eq)
        dd = peak - eq
        if dd > mdd:
            mdd, mdd_pct = dd, 100 * dd / peak if peak else 0.0
        cons = cons + 1 if t.pnl < 0 else 0
        max_cons = max(max_cons, cons)
    avg_win = gp / len(wins) if wins else 0.0
    avg_loss = -gl / len(losses) if losses else 0.0
    return {
        "trades": n,
        "wins": len(wins),
        "losses": len(losses),
        "breakeven": n - len(wins) - len(losses),
        "win_rate": 100 * len(wins) / n,
        "profit_factor": (gp / gl) if gl > 0 else None,
        "expectancy": sum(t.pnl for t in ts) / n,
        "expectancy_r": sum(t.r for t in ts) / n,
        "avg_win": avg_win,
        "avg_loss": avg_loss,
        "payoff": (avg_win / -avg_loss) if avg_loss < 0 else None,
        "gross_profit": gp,
        "gross_loss": gl,
        "net_pnl": gp - gl,
        "max_drawdown": mdd,
        "max_drawdown_pct": mdd_pct,
        "max_consecutive_losses": max_cons,
        "final_equity": capital + gp - gl,
    }


def breakdown(trades: list[TradeRec], capital: float, key: str) -> dict[str, Any]:
    groups: dict[str, list[TradeRec]] = defaultdict(list)
    for t in trades:
        groups[getattr(t, key)].append(t)
    return {k: summary(v, capital) for k, v in sorted(groups.items())}


def by_family(trades: list[TradeRec], capital: float, families: list[str]) -> dict[str, Any]:
    """Per ogni conferma: risultati delle operazioni CON e SENZA quella conferma (confronto, non causalità)."""
    out: dict[str, Any] = {}
    for f in families:
        with_f = [t for t in trades if f in t.families]
        without = [t for t in trades if f not in t.families]
        out[f] = {"with": summary(with_f, capital), "without": summary(without, capital)}
    return out


def full_report(trades: list[TradeRec], capital: float, families: list[str]) -> dict[str, Any]:
    return {
        "overall": summary(trades, capital),
        "by_direction": breakdown(trades, capital, "direction"),
        "by_timeframe": breakdown(trades, capital, "tf"),
        "by_strategy": breakdown(trades, capital, "strategy"),
        "by_confirmation": by_family(trades, capital, families),
    }
