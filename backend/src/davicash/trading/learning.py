"""Apprendimento verificabile: analizza i risultati, PROPONE modifiche ai pesi, non le applica mai da solo.

Processo obbligato (nessuna scorciatoia):
 1. analisi dei trade di un backtest -> proposta (stato 'proposed')
 2. backtest della proposta vs la strategia attuale, con divisione IN CAMPIONE / FUORI CAMPIONE (stato 'backtested')
 3. verdetto deterministico sul fuori campione
 4. approvazione ESPLICITA dell'utente (stato 'approved' -> la strategia diventa attiva)
Con pochi dati non si propone nulla: soglia minima di campione e limite di variazione per ogni modifica.
"""

from __future__ import annotations

import math
from typing import Any

MIN_SAMPLE = 30  # operazioni minime per ciascun gruppo (con/senza conferma)
MAX_DELTA = 2.0  # punti di peso per singola modifica
MAX_CHANGES = 3
MIN_EDGE_R = 0.15  # differenza minima di expectancy (in R) tra con e senza conferma
OOS_MIN_TRADES = 30
OOS_MIN_IMPROVEMENT_R = 0.05
MAX_DD_WORSENING = 0.20


def wilson_lower(wins: int, n: int, z: float = 1.64) -> float:
    """Limite inferiore (90%) dell'intervallo di Wilson per la percentuale di vittorie."""
    if n == 0:
        return 0.0
    p = wins / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    m = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return float((c - m) / d)


def _stats(rs: list[float]) -> dict[str, float]:
    n = len(rs)
    wins = sum(1 for r in rs if r > 0)
    gp, gl = sum(r for r in rs if r > 0), -sum(r for r in rs if r < 0)
    return {
        "n": n,
        "win_rate": 100 * wins / n if n else 0.0,
        "wilson_lower_win": 100 * wilson_lower(wins, n),
        "expectancy_r": sum(rs) / n if n else 0.0,
        "profit_factor": (gp / gl) if gl > 0 else float("inf") if gp > 0 else 0.0,
    }


def analyze_trades(
    trades: list[dict[str, Any]], families: list[str], weights: dict[str, float]
) -> dict[str, Any]:
    """`trades`: righe di un backtest (status, filled, r, families). Valuta ogni conferma CON/SENZA e ogni coppia."""
    done = [
        t
        for t in trades
        if t.get("filled")
        and str(t.get("status", "")).startswith("closed")
        and t.get("r") is not None
    ]
    per: dict[str, Any] = {}
    for f in families:
        w = [t["r"] for t in done if f in t["families"]]
        wo = [t["r"] for t in done if f not in t["families"]]
        per[f] = {
            "with": _stats(w),
            "without": _stats(wo),
            "edge_r": _stats(w)["expectancy_r"] - _stats(wo)["expectancy_r"],
            "reliable": len(w) >= MIN_SAMPLE and len(wo) >= MIN_SAMPLE,
        }
    pairs: list[dict[str, Any]] = []
    for i, a in enumerate(families):
        for b in families[i + 1 :]:
            rs = [t["r"] for t in done if a in t["families"] and b in t["families"]]
            if len(rs) >= MIN_SAMPLE:
                pairs.append({"pair": [a, b], **_stats(rs)})
    pairs.sort(key=lambda p: -p["expectancy_r"])
    proposals = propose(per, weights)
    return {
        "trades_analyzed": len(done),
        "per_confirmation": per,
        "best_pairs": pairs[:5],
        "proposed_changes": proposals,
        "note": (
            "campione insufficiente: nessuna modifica proposta"
            if not proposals and len(done) < 2 * MIN_SAMPLE
            else "nessuna differenza abbastanza affidabile: nessuna modifica proposta"
            if not proposals
            else "proposta da verificare con backtest fuori campione"
        ),
    }


def propose(per: dict[str, Any], weights: dict[str, float]) -> list[dict[str, Any]]:
    """Sposta fino a MAX_DELTA punti dalle conferme che peggiorano i risultati a quelle che li migliorano. Somma pesi invariata."""
    reliable = [
        (f, d["edge_r"])
        for f, d in per.items()
        if d["reliable"] and f in weights and abs(d["edge_r"]) >= MIN_EDGE_R
    ]
    ups = sorted([x for x in reliable if x[1] > 0], key=lambda x: -x[1])
    downs = sorted([x for x in reliable if x[1] < 0], key=lambda x: x[1])
    changes: list[dict[str, Any]] = []
    for (fu, eu), (fd, ed) in zip(ups, downs, strict=False):
        if len(changes) >= MAX_CHANGES:
            break
        delta = min(MAX_DELTA, weights[fd] - 1.0)
        if delta <= 0:
            continue
        changes.append(
            {
                "increase": fu,
                "decrease": fd,
                "delta": delta,
                "new_weights": {fu: weights[fu] + delta, fd: weights[fd] - delta},
                "rationale": f"{fu}: expectancy con−senza = {eu:+.2f}R · {fd}: {ed:+.2f}R (campioni ≥ {MIN_SAMPLE})",
            }
        )
    return changes


def apply_changes(weights: dict[str, float], changes: list[dict[str, Any]]) -> dict[str, float]:
    w = dict(weights)
    for c in changes:
        w[c["increase"]] += c["delta"]
        w[c["decrease"]] -= c["delta"]
    assert abs(sum(w.values()) - 100) < 1e-9
    return w


def verdict(base_oos: dict[str, Any], cand_oos: dict[str, Any]) -> dict[str, Any]:
    """Verdetto deterministico sul periodo FUORI CAMPIONE. 'recommended' solo se tutte le condizioni valgono."""
    b, c = base_oos, cand_oos
    n = c.get("trades", 0)
    checks = {
        f"almeno {OOS_MIN_TRADES} operazioni fuori campione": n >= OOS_MIN_TRADES,
        f"expectancy (R) migliore di almeno {OOS_MIN_IMPROVEMENT_R}": (c.get("expectancy_r") or 0)
        >= (b.get("expectancy_r") or 0) + OOS_MIN_IMPROVEMENT_R,
        f"drawdown non peggiore di oltre {int(MAX_DD_WORSENING * 100)}%": (
            c.get("max_drawdown") or 0
        )
        <= (b.get("max_drawdown") or 0) * (1 + MAX_DD_WORSENING) + 1e-9,
        "profit factor non peggiore": (c.get("profit_factor") or 0) >= (b.get("profit_factor") or 0)
        or b.get("profit_factor") is None,
    }
    return {"recommended": all(checks.values()), "checks": checks, "baseline": b, "candidate": c}
