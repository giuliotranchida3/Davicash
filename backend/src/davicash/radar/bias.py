"""Bias multi-timeframe (M15, H1, H4) e punteggio di allineamento. Modulo puro sul contesto «as-of».

Regola (la stessa lettura già usata dalla famiglia di conferma «htf», senza doppio conteggio nel punteggio):
  RIALZISTA  = trend SMC rialzista E chiusura sopra EMA 21
  RIBASSISTA = trend SMC ribassista E chiusura sotto EMA 21
  NEUTRO     = tutto il resto (trend assente o in contrasto con l'EMA)
Allineamento = (TF nella direzione dominante) / (TF con dati disponibili). Esempio: M15 rialzista, H1 rialzista,
H4 neutro -> 2/3 = 66%. Servono almeno 2 TF con dati, altrimenti «n/d».
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from davicash.trading.context import MarketContext

LABEL = {"bull": "Rialzista", "bear": "Ribassista", "neutral": "Neutro"}


def tf_bias(ctx: MarketContext, tf: str, t: datetime, min_bars: int) -> dict[str, Any]:
    S = ctx.states.get(tf)
    if S is None or S.status != "ok":
        return {"tf": tf, "bias": None, "reason": "dati insufficienti"}
    j = S.closed_index_at(t)
    if j < min_bars or S.ema[j] is None:
        return {"tf": tf, "bias": None, "reason": "dati insufficienti"}
    tr, close, e = S.trend(j), S.bars[j].c, S.ema[j]
    side = "bull" if close > e else "bear"  # type: ignore[operator]
    bias = tr if tr in ("bull", "bear") and tr == side else "neutral"
    return {
        "tf": tf,
        "bias": bias,
        "label": LABEL[bias],
        "trend": tr,
        "ema_side": side,
        "close": close,
        "ema21": e,
        "bar_close_ts": S.close_ts[j].isoformat(),
    }


def mtf_bias(
    ctx: MarketContext, t: datetime, tfs: tuple[str, ...], min_bars: int = 60
) -> dict[str, Any]:
    rows = [tf_bias(ctx, tf, t, min_bars) for tf in tfs]
    avail = [r for r in rows if r["bias"] is not None]
    out: dict[str, Any] = {"tfs": rows, "available": len(avail) >= 2}
    if len(avail) < 2:
        out.update(direction=None, alignment=None, reason="servono almeno 2 timeframe con dati")
        return out
    n = {k: sum(1 for r in avail if r["bias"] == k) for k in ("bull", "bear", "neutral")}
    if n["bull"] > n["bear"]:
        direction = "bull"
    elif n["bear"] > n["bull"]:
        direction = "bear"
    else:
        direction = "neutral"
    top = max(n["bull"], n["bear"])
    out.update(
        direction=direction,
        counts=n,
        alignment=round(top / len(avail), 4)
        if direction != "neutral"
        else 0.0,  # parità/neutro: nessun allineamento
        n_available=len(avail),
        formula="TF nella direzione dominante / TF con dati",
    )
    return out


def alignment_for(view: dict[str, Any], direction: str) -> float | None:
    """Quota di TF con dati concordi con `direction` (bull|bear). None se il bias non è disponibile."""
    if not view.get("available"):
        return None
    avail = [r for r in view["tfs"] if r["bias"] is not None]
    return sum(1 for r in avail if r["bias"] == direction) / len(avail)
