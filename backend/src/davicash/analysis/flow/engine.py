"""Eventi di flusso (categoria `flow`). Solo barre <= i: nessun lookahead.

Ogni evento riporta `quality`: quali campi sono OSSERVATI, STIMATI, INTERPRETATI.
- OSSERVATO: volume tick del provider (se presente), prezzi OHLC, range/ATR.
- STIMA: quota buy/sell (posizione della chiusura nel range), delta, CVD.
- INTERPRETAZIONE: 'pressione', 'accumulazione', 'distribuzione' (regole algoritmiche, non ordini reali).
Il volume è TICK (numero di aggiornamenti di prezzo del provider spot/CFD): NON è il volume COMEX.
"""

from __future__ import annotations

from typing import Any

from davicash.analysis.flow.metrics import (
    buy_pct,
    clv,
    est_delta,
    median,
    robust_z,
    volume_available,
)
from davicash.analysis.flow.params import FlowParams
from davicash.analysis.flow.types import FBar, FlowResult
from davicash.analysis.indicators import atr
from davicash.analysis.types import TAEvent


def analyze_flow(
    bars: list[FBar], tf: str, params: FlowParams | None = None, persist_from: int | None = None
) -> FlowResult:
    p = params or FlowParams()
    n = len(bars)
    has_vol = volume_available(bars)
    if n < p.min_bars:
        return FlowResult(
            tf,
            "insufficient_data",
            [],
            {"status": "insufficient_data", "bars": n, "has_volume": has_vol},
        )
    atr_v = atr([b.as_bar() for b in bars], p.atr_period)
    events: list[TAEvent] = []
    last_accum = -(10**9)

    for i in range(max(p.vol_window, p.accum_window), n):
        b, a = bars[i], atr_v[i]
        if a is None or a <= 0:
            continue
        rng_atr = (b.h - b.l) / a
        bp = buy_pct(b)
        direction_candle = "bull" if b.c > b.o else "bear" if b.c < b.o else "neutral"
        win = [x.v for x in bars[i - p.vol_window : i]]
        med = median(win) if has_vol else 0.0
        z = robust_z(b.v, win) if has_vol else None
        ratio = b.v / med if has_vol and med > 0 else None
        base: dict[str, Any] = {
            "timeframe": tf,
            "volume": b.v if has_vol else None,
            "volume_kind": "tick_volume" if has_vol else "none",
            "range_atr": rng_atr,
        }

        def ev(
            kind: str, direction: str, b: FBar = b, base: dict[str, Any] = base, **d: Any
        ) -> None:
            events.append(TAEvent(tf, b.ts, "flow", kind, direction, b.c, {**base, **d}))

        if has_vol and z is not None and z >= p.spike_z:
            ev(
                "volume_spike",
                "neutral",
                z=z,
                median=med,
                size_ratio=ratio,
                quality={"volume": "observed", "z": "estimate", "spike": "interpretation"},
            )
        if rng_atr >= p.range_expansion_atr:
            ev(
                "range_expansion",
                direction_candle,
                quality={"range": "observed", "direction": "interpretation"},
            )

        active = (
            (ratio is not None and ratio >= p.pressure_vol_ratio)
            if has_vol
            else rng_atr >= p.pressure_range_atr
        )
        if bp is not None and active:
            side = (
                "buy" if bp >= p.pressure_buy_pct else "sell" if bp <= p.pressure_sell_pct else None
            )
            if side:
                d_est = est_delta(b)
                ev(
                    f"{side}_pressure",
                    "bull" if side == "buy" else "bear",
                    buy_pct=bp,
                    sell_pct=100 - bp,
                    size_basis="tick_volume" if has_vol else "range_atr",
                    size_ratio=ratio if has_vol else rng_atr,
                    delta_estimate=d_est,
                    open=b.o,
                    high=b.h,
                    low=b.l,
                    quality={
                        "volume": "observed" if has_vol else "unavailable",
                        "buy_pct": "estimate",
                        "delta": "estimate" if has_vol else "unavailable",
                        "pressure": "interpretation",
                    },
                )

        if i - last_accum >= p.accum_window:
            w = bars[i - p.accum_window + 1 : i + 1]
            hi, lo = max(x.h for x in w), min(x.l for x in w)
            progress = abs(w[-1].c - w[0].c)
            if hi - lo <= p.accum_range_atr * a and progress <= p.accum_progress_atr * a:
                if has_vol:
                    tot = sum(x.v for x in w)
                    ratio_net = sum((est_delta(x) or 0.0) for x in w) / tot if tot > 0 else 0.0
                else:
                    cs = [clv(x) for x in w]
                    ratio_net = sum(c or 0.0 for c in cs) / len(cs)
                if abs(ratio_net) >= p.accum_ratio:
                    last_accum = i
                    ev(
                        "accumulation_candidate" if ratio_net > 0 else "distribution_candidate",
                        "bull" if ratio_net > 0 else "bear",
                        flow_ratio=ratio_net,
                        window=p.accum_window,
                        zone_top=hi,
                        zone_bottom=lo,
                        basis="volume_weighted_clv" if has_vol else "clv_only",
                        quality={
                            "range": "observed",
                            "flow_ratio": "estimate",
                            "accumulation_distribution": "interpretation",
                        },
                    )

    idx = {b.ts: i for i, b in enumerate(bars)}
    lo_i = max(p.min_bars, persist_from if persist_from is not None else p.min_bars)
    events = sorted((e for e in events if idx[e.ts] >= lo_i), key=lambda e: (e.ts, e.kind))
    w = bars[-p.accum_window :]
    if has_vol and sum(x.v for x in w) > 0:
        d = sum(est_delta(x) or 0.0 for x in w)
        net = d / sum(x.v for x in w)
    else:
        cs = [clv(x) for x in w]
        net = sum(c or 0.0 for c in cs) / len(cs)
    snap = {
        "status": "ok",
        "bars": n,
        "has_volume": has_vol,
        "version": "flow-1",
        "volume_kind": "tick_volume" if has_vol else "none",
        "window": p.accum_window,
        "net_flow_ratio": net,
        "buy_pct_window": 50 * (1 + net),
        "sell_pct_window": 50 * (1 - net),
        "quality": {"buy_sell_pct": "estimate", "volume": "observed" if has_vol else "unavailable"},
    }
    return FlowResult(tf, "ok", events, snap)
