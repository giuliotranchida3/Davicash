"""Regime di volatilità (ATR 14 M15, percentile) e comportamento per sessione. Modulo puro.

Percentile = rango medio (0-100) dell'ATR attuale tra i valori ATR della finestra storica (i valori uguali contano metà).
Classi: bassa (< vol_low_pct), normale, alta (>= vol_high_pct), estrema (>= vol_extreme_pct).
Regime di mercato (interpretazione): rapporto di efficienza di Kaufman su N barre = |variazione netta| / somma dei movimenti;
>= 0.35 «trend», < 0.20 «laterale», altrimenti «misto».
"""

from __future__ import annotations

from typing import Any

CLASSES = {
    "low": "Bassa volatilità",
    "normal": "Volatilità normale",
    "high": "Alta volatilità",
    "extreme": "Volatilità estrema",
}


def percentile_rank(values: list[float], x: float) -> float:
    """Rango percentile «medio»: i valori uguali contano metà (una serie piatta dà 50, non 100)."""
    below = sum(1 for v in values if v < x)
    equal = sum(1 for v in values if v == x)
    return 100.0 * (below + 0.5 * equal) / len(values)


def vol_regime(
    atr_series: list[float | None], i: int, window: int, low: float, high: float, extreme: float
) -> dict[str, Any]:
    """ATR alla barra i e suo percentile sulle ultime `window` barre (inclusa la corrente)."""
    cur = atr_series[i] if 0 <= i < len(atr_series) else None
    if cur is None:
        return {"available": False, "reason": "ATR non ancora disponibile"}
    hist = [v for v in atr_series[max(0, i - window + 1) : i + 1] if v is not None]
    if len(hist) < min(window, 100):
        return {
            "available": False,
            "reason": f"storico insufficiente ({len(hist)} barre, servono almeno {min(window, 100)})",
        }
    pr = percentile_rank(hist, cur)
    cls = "extreme" if pr >= extreme else "high" if pr >= high else "low" if pr < low else "normal"
    return {
        "available": True,
        "atr": cur,
        "percentile": round(pr, 1),
        "class": cls,
        "label": CLASSES[cls],
        "window_bars": len(hist),
        "min": min(hist),
        "max": max(hist),
        "median": sorted(hist)[len(hist) // 2],
    }


def efficiency_ratio(closes: list[float], n: int = 40) -> float | None:
    if len(closes) < n + 1:
        return None
    seg = closes[-(n + 1) :]
    path = sum(abs(seg[k] - seg[k - 1]) for k in range(1, len(seg)))
    return abs(seg[-1] - seg[0]) / path if path > 0 else None


def market_regime(closes: list[float], n: int = 40) -> dict[str, Any]:
    er = efficiency_ratio(closes, n)
    if er is None:
        return {"available": False, "reason": f"servono almeno {n + 1} chiusure"}
    kind = "trend" if er >= 0.35 else "range" if er < 0.20 else "mixed"
    return {
        "available": True,
        "efficiency_ratio": round(er, 3),
        "regime": kind,
        "label": {"trend": "In tendenza", "range": "Laterale", "mixed": "Misto"}[kind],
        "bars": n,
        "kind": "interpretation",
    }


def session_behaviour(instances: list[dict[str, Any]], days: int = 10) -> dict[str, Any]:
    """Comportamento medio per sessione sulle ultime `days` istanze CHIUSE con dati sufficienti.

    `instances`: output di analysis.sessions.build_sessions()['sessions'] (con open/close/high/low). Statistiche
    descrittive su un campione piccolo: `n` è sempre mostrato; non sono previsioni."""
    out: dict[str, Any] = {}
    keys = {s["key"] for s in instances}
    for k in sorted(keys):
        rows = [
            s
            for s in instances
            if s["key"] == k
            and s["status"] == "closed"
            and s["coverage"] >= 0.8
            and s.get("close") is not None
            and s.get("open") is not None
        ][-days:]
        if not rows:
            out[k] = {"n": 0, "reason": "nessuna sessione chiusa con dati sufficienti"}
            continue
        ranges = [r["range"] for r in rows]
        nets = [r["close"] - r["open"] for r in rows]
        out[k] = {
            "n": len(rows),
            "avg_range": round(sum(ranges) / len(rows), 3),
            "avg_abs_net": round(sum(abs(x) for x in nets) / len(rows), 3),
            "avg_net": round(sum(nets) / len(rows), 3),
            "up_days": sum(1 for x in nets if x > 0),
            "down_days": sum(1 for x in nets if x < 0),
            "tendency": "rialzista"
            if sum(1 for x in nets if x > 0) > 0.6 * len(rows)
            else "ribassista"
            if sum(1 for x in nets if x < 0) > 0.6 * len(rows)
            else "senza tendenza netta",
            "kind": "observed",
        }
    return out
