"""Lettura del Radar a un istante (as-of): modulo puro sul contesto multi-timeframe. STESSA funzione per live e backtest."""

from __future__ import annotations

from typing import Any

from davicash.analysis.sessions import killzone_state
from davicash.radar.bias import mtf_bias
from davicash.radar.levels import htf_levels, midnight_open_price
from davicash.radar.volatility import market_regime, vol_regime
from davicash.trading.context import MarketContext, TFState
from davicash.trading.params import RadarParams

LEVEL_BARS = 1500  # ~15 giorni di M15: bastano per giorno e settimana precedenti


def radar_tfs(p: RadarParams) -> set[str]:
    """Timeframe che il Radar legge oltre a quelli della strategia."""
    return {"M15", *p.bias_tfs}


def enabled_sessions(p: RadarParams) -> dict[str, bool]:
    return {"tokyo": p.sess_tokyo, "london": p.sess_london, "newyork": p.sess_newyork}


def build_view(
    ctx: MarketContext,
    t: Any,
    p: RadarParams,
    min_bars: int,
    macro: dict[str, Any] | None = None,
    slippage: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """`t` = istante della decisione (chiusura della barra del segnale). Usa solo barre chiuse a `t`."""
    en = enabled_sessions(p)
    ks = killzone_state(t, en, p.post_kz_minutes)
    ks["filter_on"] = p.session_filter
    ks["enabled"] = en
    ks["allowed"] = (not p.session_filter) or bool(ks["active"])
    view: dict[str, Any] = {"asof": t.isoformat(), "sessions": ks}
    V: TFState | None = ctx.states.get("M15")
    j = V.closed_index_at(t) if V is not None and V.status == "ok" else -1
    if V is not None and V.status == "ok" and j >= min_bars:
        view["vol"] = vol_regime(
            V.atr, j, p.vol_window_bars, p.vol_low_pct, p.vol_high_pct, p.vol_extreme_pct
        )
        view["regime"] = market_regime([b.c for b in V.bars[max(0, j - 80) : j + 1]])
        bars = V.bars[max(0, j - LEVEL_BARS) : j + 1]
        view["levels"] = htf_levels(bars, V.bars[j].c, V.atr[j], midnight_open_price(bars, t))
        view["price"] = V.bars[j].c
    else:
        why = "M15 non disponibile o storico insufficiente"
        view["vol"] = {"available": False, "reason": why}
        view["regime"] = {"available": False, "reason": why}
        view["levels"] = {"available": False, "levels": [], "reason": why}
    view["bias"] = mtf_bias(ctx, t, p.bias_tfs, min_bars)
    view["macro"] = macro or {
        "available": False,
        "reason": "DXY/US10Y non collegati: nessun effetto sul punteggio",
    }
    view["slippage"] = slippage or {"available": False, "count": 0, "source": "simulated"}
    return view
