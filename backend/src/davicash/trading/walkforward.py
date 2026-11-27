"""Walk-Forward Gate: valida una strategia SOLO con criteri statistici realmente calcolati. Mai «validata» per un buon backtest.

Metodo: il periodo è diviso in K finestre consecutive; in ciascuna, la parte iniziale è «in campione» (IS) e la finale «fuori
campione» (OOS). I PARAMETRI SONO FISSI (non si ottimizzano per finestra): il test misura la stabilità fuori campione della
strategia così com'è. Se i parametri sono stati scelti guardando questi stessi dati, il risultato è ottimistico: il gate non può
saperlo, quindi per il giudizio finale servono dati mai visti (vedi flusso «Apprendimento»).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import Any

from davicash.trading.stats import TradeRec, summary


@dataclass(frozen=True)
class GateParams:
    min_folds: int = 3  # finestre completate
    min_oos_trades: int = 30  # operazioni OOS totali (campione minimo per una statistica sensata)
    min_profit_factor: float = 1.2  # PF OOS aggregato
    min_expectancy_r: float = 0.0  # expectancy OOS (in R) strettamente positiva
    max_drawdown_pct: float = 10.0  # drawdown massimo OOS (% del capitale)
    min_positive_folds: float = 0.6  # quota di finestre OOS in utile
    min_pf_ratio: float = 0.5  # PF OOS / PF IS: sotto, la strategia si degrada fuori campione

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def make_folds(
    start: datetime, end: datetime, k: int, oos_fraction: float
) -> list[dict[str, datetime]]:
    """K finestre uguali e consecutive; in ognuna l'ultima quota `oos_fraction` è fuori campione."""
    if k < 1 or not (0 < oos_fraction < 1) or end <= start:
        raise ValueError("parametri walk-forward non validi")
    total = (end - start) / k
    out = []
    for i in range(k):
        a = start + total * i
        b = a + total
        cut = a + (b - a) * (1 - oos_fraction)
        out.append({"start": a, "split": cut, "end": b})
    return out


def _pf(r: dict[str, Any]) -> float | None:
    return r.get("profit_factor")


def evaluate_gate(
    folds: list[dict[str, Any]], capital: float, gp: GateParams | None = None
) -> dict[str, Any]:
    """folds: [{start, split, end, is: summary, oos: summary, oos_trades: [TradeRec]}]. Restituisce criteri e verdetto.

    Il «progresso» = criteri soddisfatti / criteri totali (mai un numero inventato). VALIDATA solo se TUTTI sono soddisfatti."""
    gp = gp or GateParams()
    done = [f for f in folds if f.get("oos") is not None]
    oos_trades: list[TradeRec] = [t for f in done for t in f.get("oos_trades", [])]
    oos = summary(oos_trades, capital)
    is_all = summary([t for f in done for t in f.get("is_trades", [])], capital)
    pos = [f for f in done if (f["oos"].get("net_pnl") or 0.0) > 0]
    pf_oos, pf_is = _pf(oos), _pf(is_all)
    ratio = (pf_oos / pf_is) if pf_oos is not None and pf_is else None

    def crit(
        id_: str, label: str, value: Any, threshold: Any, ok: bool | None, fmt: str
    ) -> dict[str, Any]:
        return {
            "id": id_,
            "label": label,
            "value": value,
            "threshold": threshold,
            "passed": ok,
            "text": fmt,
        }

    n_oos = oos["trades"]
    criteria = [
        crit(
            "folds",
            "Finestre completate",
            len(done),
            gp.min_folds,
            len(done) >= gp.min_folds,
            f"{len(done)} / {gp.min_folds}",
        ),
        crit(
            "oos_trades",
            "Operazioni fuori campione",
            n_oos,
            gp.min_oos_trades,
            n_oos >= gp.min_oos_trades,
            f"{n_oos} / {gp.min_oos_trades}",
        ),
        crit(
            "pf",
            "Profit Factor OOS",
            pf_oos,
            gp.min_profit_factor,
            None if pf_oos is None else pf_oos >= gp.min_profit_factor,
            "n/d" if pf_oos is None else f"{pf_oos:.2f} ≥ {gp.min_profit_factor:.2f}",
        ),
        crit(
            "expectancy",
            "Expectancy OOS (R)",
            oos["expectancy_r"],
            gp.min_expectancy_r,
            None if n_oos == 0 else oos["expectancy_r"] > gp.min_expectancy_r,
            "n/d" if n_oos == 0 else f"{oos['expectancy_r']:+.2f} R > {gp.min_expectancy_r:g}",
        ),
        crit(
            "drawdown",
            "Drawdown massimo OOS",
            oos["max_drawdown_pct"],
            gp.max_drawdown_pct,
            None if n_oos == 0 else oos["max_drawdown_pct"] <= gp.max_drawdown_pct,
            "n/d" if n_oos == 0 else f"{oos['max_drawdown_pct']:.1f}% ≤ {gp.max_drawdown_pct:g}%",
        ),
        crit(
            "positive_folds",
            "Finestre OOS in utile",
            (len(pos) / len(done)) if done else None,
            gp.min_positive_folds,
            None if not done else len(pos) / len(done) >= gp.min_positive_folds,
            "n/d" if not done else f"{len(pos)}/{len(done)} ≥ {gp.min_positive_folds:.0%}",
        ),
        crit(
            "degradation",
            "PF OOS / PF in campione",
            ratio,
            gp.min_pf_ratio,
            None if ratio is None else ratio >= gp.min_pf_ratio,
            "n/d" if ratio is None else f"{ratio:.2f} ≥ {gp.min_pf_ratio:.2f}",
        ),
    ]
    passed = sum(1 for c in criteria if c["passed"] is True)
    undetermined = [c["label"] for c in criteria if c["passed"] is None]
    failed = [c["label"] for c in criteria if c["passed"] is False]
    validated = passed == len(criteria)
    return {
        "criteria": criteria,
        "progress": round(passed / len(criteria), 3),
        "passed": passed,
        "total": len(criteria),
        "folds_completed": len(done),
        "folds_total": len(folds),
        "validated": validated,
        "verdict": "VALIDATA (tutti i criteri soddisfatti)" if validated else "NON VALIDATA",
        "missing": failed + undetermined,
        "oos": oos,
        "in_sample": is_all,
        "checkpoints": [
            {
                "start": f["start"].isoformat(),
                "split": f["split"].isoformat(),
                "end": f["end"].isoformat(),
                "oos_trades": (f.get("oos") or {}).get("trades"),
                "oos_net_pnl": (f.get("oos") or {}).get("net_pnl"),
                "oos_profit_factor": (f.get("oos") or {}).get("profit_factor"),
            }
            for f in folds
        ],
        "params": gp.to_dict(),
        "method": "parametri fissi; finestre consecutive con coda fuori campione (vedi docs/radar.md)",
    }


def fold_bounds_text(f: dict[str, datetime]) -> str:
    return f"{f['start']:%Y-%m-%d} → {f['end']:%Y-%m-%d} (OOS dal {f['split']:%Y-%m-%d})"


def slice_days(a: datetime, b: datetime) -> float:
    return (b - a) / timedelta(days=1)


# ----------------------------------------------------------------------------- esecuzione
def trade_recs(res: Any) -> list[TradeRec]:
    """Operazioni eseguite e chiuse di un BacktestResult (stessa regola del report del backtest)."""
    return [
        TradeRec(
            bt.tf,
            bt.direction,
            bt.result.pnl,
            bt.result.r or 0.0,
            bt.result.entry_ts or bt.created_ts,
            bt.result.exit_ts or bt.created_ts,
            tuple(bt.families),
            "wf",
            bt.score,
        )
        for bt in res.trades
        if bt.result.filled and bt.result.final
    ]


def run_walk_forward(
    bars: dict[str, Any],
    tf: str,
    start: datetime,
    end: datetime,
    k: int,
    oos_fraction: float,
    strategy: Any,
    risk: Any,
    inst: Any,
    sim: Any,
    news_events: list[Any] | None = None,
    news_params: Any = None,
    decay: Any = None,
    radar: Any = None,
    gp: GateParams | None = None,
) -> dict[str, Any]:
    """Esegue il backtest su ogni finestra IS/OOS (stessa logica del live: decide()/simulate()) e valuta il gate."""
    from davicash.trading.backtest import run_backtest

    folds = make_folds(start, end, k, oos_fraction)
    out: list[dict[str, Any]] = []
    for f in folds:
        a = run_backtest(
            bars,
            tf,
            f["start"],
            f["split"],
            strategy,
            risk,
            inst,
            sim,
            news_events,
            news_params,
            None,
            decay,
            radar,
        )
        b = run_backtest(
            bars,
            tf,
            f["split"],
            f["end"],
            strategy,
            risk,
            inst,
            sim,
            news_events,
            news_params,
            None,
            decay,
            radar,
        )
        ra, rb = trade_recs(a), trade_recs(b)
        out.append(
            {
                **f,
                "is": summary(ra, risk.capital),
                "oos": summary(rb, risk.capital),
                "is_trades": ra,
                "oos_trades": rb,
            }
        )
    gate = evaluate_gate(out, risk.capital, gp)
    gate["folds"] = [
        {
            "start": f["start"].isoformat(),
            "split": f["split"].isoformat(),
            "end": f["end"].isoformat(),
            "is": f["is"],
            "oos": f["oos"],
        }
        for f in out
    ]
    return gate
