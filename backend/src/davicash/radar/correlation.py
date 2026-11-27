"""Correlazione XAU/USD con DXY e US10Y su finestre definite, e divergenze. Modulo puro.

NON presume che la correlazione sia costante: la calcola (Pearson sui RENDIMENTI, mai sui livelli) su tre finestre di barre
M15 allineate per timestamp (default 16 = 4 ore, 96 = 1 giorno, 480 = 5 giorni). La relazione «abituale» è il segno della
finestra più lunga, se significativa (|r| >= soglia). Divergenza = la relazione di breve periodo è opposta a quella abituale
(correlazione a 96 barre di segno contrario e significativa) oppure, nell'ultima finestra breve, i due strumenti si muovono
nella direzione sbagliata rispetto alla relazione abituale. Senza dati (provider non collegato) restituisce «non disponibile».
"""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any

Series = list[tuple[datetime, float]]


def pearson(x: list[float], y: list[float]) -> float | None:
    n = len(x)
    if n < 8 or n != len(y):
        return None
    mx, my = sum(x) / n, sum(y) / n
    sxx = sum((a - mx) ** 2 for a in x)
    syy = sum((b - my) ** 2 for b in y)
    if sxx <= 0 or syy <= 0:
        return None
    return sum((a - mx) * (b - my) for a, b in zip(x, y, strict=True)) / math.sqrt(sxx * syy)


def returns(s: Series) -> dict[datetime, float]:
    out: dict[datetime, float] = {}
    for k in range(1, len(s)):
        prev = s[k - 1][1]
        if prev:
            out[s[k][0]] = s[k][1] / prev - 1.0
    return out


def aligned(a: Series, b: Series) -> tuple[list[datetime], list[float], list[float]]:
    ra, rb = returns(a), returns(b)
    ts = sorted(set(ra) & set(rb))
    return ts, [ra[t] for t in ts], [rb[t] for t in ts]


def _sign(v: float) -> int:
    return 1 if v > 0 else -1 if v < 0 else 0


def macro_view(
    name: str, gold: Series, other: Series | None, windows: tuple[int, int, int], min_abs: float
) -> dict[str, Any]:
    """Vista di uno strumento macro rispetto all'oro. `other` None/vuoto = fonte non collegata."""
    if not other:
        return {
            "name": name,
            "available": False,
            "status": "pending_connection",
            "reason": "fonte dati non collegata o senza dati",
        }
    ts, xg, xo = aligned(gold, other)
    w_short, w_mid, w_long = windows
    corr: dict[str, float | None] = {}
    used: dict[str, int] = {}
    for w in windows:
        n = min(w, len(ts))
        corr[str(w)] = pearson(xg[-n:], xo[-n:]) if n >= 8 else None
        used[str(w)] = n
    base = corr[str(w_long)]
    out: dict[str, Any] = {
        "name": name,
        "available": True,
        "corr": {k: (round(v, 3) if v is not None else None) for k, v in corr.items()},
        "n": used,
        "last": other[-1][1],
        "last_ts": other[-1][0].isoformat(),
        "series": [round(v, 5) for _, v in other[-48:]],
        "kind": "observed",
    }
    if len(other) >= 2 and other[-2][1]:
        out["change"] = other[-1][1] - other[-2][1]
        out["change_pct"] = round(100 * (other[-1][1] / other[-2][1] - 1), 4)
    k = min(w_short, len(other) - 1)
    out["move"] = 0.0
    if k >= 2 and other[-1 - k][1]:
        out["move"] = other[-1][1] / other[-1 - k][1] - 1.0
    out["direction"] = "su" if out["move"] > 0 else "giù" if out["move"] < 0 else "fermo"
    if base is None or abs(base) < min_abs:
        out.update(
            expected=None,
            status="neutral",
            detail="correlazione abituale non significativa: nessuna indicazione",
        )
        return out
    s_base = _sign(base)
    out["expected"] = "inversa" if s_base < 0 else "diretta"
    mid = corr[str(w_mid)]
    div_corr = mid is not None and abs(mid) >= min_abs and _sign(mid) != s_base
    # movimento breve dell'oro nella stessa finestra
    g_move = (gold[-1][1] / gold[-1 - k][1] - 1.0) if len(gold) > k and gold[-1 - k][1] else 0.0
    out["gold_move"] = g_move
    div_move = (
        _sign(g_move) != 0
        and _sign(out["move"]) != 0
        and _sign(g_move) * _sign(out["move"]) != s_base
    )
    if div_corr or div_move:
        out["status"] = "divergence"
        out["detail"] = f"{name}: relazione abituale {out['expected']} (r={base:.2f}), ma " + (
            "la correlazione a breve è di segno opposto"
            if div_corr
            else "negli ultimi movimenti i due strumenti vanno contro la relazione abituale"
        )
    else:
        out["status"] = "coherent"
        out["detail"] = f"{name}: relazione {out['expected']} (r={base:.2f}) rispettata"
    return out


def supports(view: dict[str, Any], bull: bool) -> str | None:
    """Cosa suggerisce lo strumento per un trade sull'oro: 'support' | 'contrary' | None (nessuna indicazione).

    Con relazione abituale inversa, strumento in salita -> pressione ribassista sull'oro (e viceversa); con relazione diretta il contrario."""
    if (
        not view.get("available")
        or view.get("expected") is None
        or view.get("direction") == "fermo"
    ):
        return None
    other_up = view["direction"] == "su"
    gold_pressure_up = other_up if view["expected"] == "diretta" else not other_up
    return "support" if gold_pressure_up == bull else "contrary"
